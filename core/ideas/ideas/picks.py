"""Today's picks / breakout watch board (R-093; T-324 backend, T-325 selection rule, T-326 tracking).

DECISION SUPPORT ONLY. Nothing here approves a trade, creates an idea, sends an alert or touches a broker. The board
reads the live "approaching" stock setups the idea engine already ranks (same scan as /ideas/top), reuses their
levels_if_triggered unchanged, adds live data from the signal engine's scanner over loopback, scores each setup with a
documented composite (docs/designs/T-324-picks.md), keeps the best `max_picks` frozen between configured re-rank times
and follows each pick from WATCHING to its outcome. Every threshold lives in config/picks.yaml.

Layout: pure functions (components, scoring, slotting, lifecycle) first, then PicksStore (SQLite via the idea store's
connect helper: WAL + busy_timeout, idempotent CREATE IF NOT EXISTS, nothing is ever deleted), then PicksService (async
orchestration: reads, engine fetch, one evaluation at a time, supervised worker).
"""
from __future__ import annotations

import asyncio
import json
import math
import logging

from shared.contracts.money import rupees
import os
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote

import yaml

from config_cache import load_yaml
from ideas.ideas import ban_gate
from shared.session import IST
from ideas import clock as clk
from ideas import reward_risk

_log = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
PICKS_CONFIG = CONFIG_DIR / "picks.yaml"
from shared.contracts.risk_rules import RISK_CONFIG   # T-2144: one path of risk.yaml
IDEAS_CONFIG = CONFIG_DIR / "ideas.yaml"

PRE = ("WATCHING", "NEAR")
OPEN_STATUSES = ("TRIGGERED", "ACTIVE", "T1", "T2", "T3")
COMPONENTS = ("momentum", "proximity", "rvol", "market", "rr", "liquidity", "compression")
ENGINE_URL_ENV = "SIGNAL_ENGINE_URL"
NO_BACKTEST = "NO_BACKTEST_EVIDENCE"   # R-094: flagged in blocked_by, shown, but never stops a pick (informational)
MISSING_BACKTEST = {"verdict": None, "n": None, "hit_rate": None, "hit_rate_ci": None, "mean_r_after_costs": None,
                    "window": None, "source": None, "status": "MISSING", "reason": "no cached backtest evidence"}
NO_ACK = {"state": "NONE", "at": None, "by": None}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS picks_rows (
  session TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  listed TEXT NOT NULL, slot INTEGER, status TEXT NOT NULL, score REAL,
  triggered_at TEXT, triggered_price REAL, outcome_result TEXT, outcome_r REAL, idea_id TEXT,
  row_json TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY (session, symbol, side));
CREATE TABLE IF NOT EXISTS picks_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  at TEXT NOT NULL, event TEXT NOT NULL, price REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS picks_events_session ON picks_events(session, event_id);
CREATE TABLE IF NOT EXISTS picks_sessions (
  session TEXT PRIMARY KEY, formed_at TEXT, done_slots_json TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


# --------------------------------------------------------------------------------------------- configuration
class PicksConfigError(ValueError):
    pass


def _hhmm(value: Any, name: str) -> dtime:
    try:
        return dtime.fromisoformat(str(value))
    except ValueError as exc:
        raise PicksConfigError(f"{name}: not HH:MM ({value!r})") from exc


def _schedule_time(value: Any, name: str, day) -> dtime:
    """T-873: 'HH:MM' (a labelled policy literal) or a session-schedule anchor ('CM_CAS.close'), resolved for ``day``."""
    import shared.session
    try:
        resolved = shared.session.resolve_time(value, day)
    except Exception as exc:  # noqa: BLE001 - a bad value is a config error
        raise PicksConfigError(f"{name}: not HH:MM or a schedule anchor ({value!r})") from exc
    if resolved is None:
        raise PicksConfigError(f"{name}: the session schedule has no {value!r} for {day}")
    return resolved


def session_end_on(cfg: dict, day) -> dtime:
    """T-873: when picks stop tracking on ``day`` (the anchor resolved in that day's schedule era)."""
    spec = cfg.get("session_end_spec")
    if spec is None:
        return cfg["session_end"]
    try:
        return _schedule_time(spec, "session_end_ist", day)
    except PicksConfigError:
        return cfg["session_end"]


def session_open_on(day) -> dtime | None:
    """T-873: the continuous-session open from the schedule (was a 09:15 literal); None when the schedule is unreadable."""
    import shared.session
    try:
        return shared.session.resolve_time("CM_CAS.open", day)
    except Exception:  # noqa: BLE001 - unreadable schedule: no session (fail closed)
        return None


def _num(value: Any) -> float | None:
    """A finite number or None (T375-F3: NaN and +-inf are not levels; bool and str are not numbers)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def load_config(picks_path: Path | None = None, risk_path: Path | None = None,
                ideas_path: Path | None = None) -> dict:
    """picks.yaml resolved against risk.yaml (min R:R, last entry) and ideas.yaml (entry buffer, max gap, flash stop ATR).
    Raises PicksConfigError when anything needed is missing: the board then reports the reason and shows nothing."""
    try:
        raw = load_yaml(picks_path or PICKS_CONFIG) or {}   # T-1515: each parsed once per file content
        risk = load_yaml(risk_path or RISK_CONFIG) or {}
        ideas = load_yaml(ideas_path or IDEAS_CONFIG) or {}
        board, tracking, selection = raw["board"], raw["tracking"], raw["selection"]
        entry = risk.get("entry") or {}
        equity = ideas["equity"]
        cfg = {
            "max_picks": int(board["max_picks"]), "max_triggered": int(board["max_triggered_per_day"]),
            "more_max": int(board["more_max"]),
            "rescore": sorted(_hhmm(t, "rescore_times_ist") for t in board["rescore_times_ist"]),
            "replace_margin": float(board["replace_margin"]), "evaluate_seconds": max(1.0, float(board["evaluate_seconds"])),
            "near_atr": float(tracking["near_atr"]), "near_exit_factor": float(tracking["near_exit_factor"]),
            "confirm_on_close": bool(tracking["confirm_on_close"]),
            "last_entry": _schedule_time(tracking.get("last_entry_ist") or entry.get("last_new_entry_time_ist"), "last_entry",
                                         clk.now(IST).date()),   # T-874: may be a schedule anchor
            "session_end": _schedule_time(tracking["session_end_ist"], "session_end_ist", clk.now(IST).date()),
            "session_end_spec": tracking["session_end_ist"],   # T-873: resolved per day by session_end_on
            "max_tick_age": float(tracking["max_tick_age_seconds"]),
            "engine_timeout": float(tracking["engine_timeout_seconds"]),
            "lookups_max": int(tracking["indicator_lookups_max"]),
            "min_rr": _num(selection.get("min_rr")) if selection.get("min_rr") is not None else _num(entry.get("min_risk_reward")),
            "enforce_min_rr": bool(selection["enforce_min_rr"]),
            "weights": {k: float(selection["weights"][k]) for k in COMPONENTS},
            "comp": dict(selection["components"]), "index_symbols": list(selection["index_symbols"]),
            "buffer_pct": float(equity["entry_buffer_pct"]), "max_gap_atr": float(equity["max_gap_atr"]),
            "flash_stop_atr": float(equity["flash"]["stop_atr"]), "lookback": int(equity["breakout"]["lookback_sessions"]),
            "algorithm_version": raw.get("algorithm_version"),
            "gate_mode": (risk.get("backtest_gate") or {}).get("mode"),
            "rr_basis": reward_risk.basis_of(entry),   # T-1522: the gate's basis, judged against the same minimum
        }
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise PicksConfigError(f"{type(exc).__name__}: {exc}"[:300]) from exc
    if cfg["min_rr"] is None:
        raise PicksConfigError("min reward:risk is not set (picks.selection.min_rr or risk.yaml entry.min_risk_reward)")
    return cfg


# --------------------------------------------------------------------------------------------- score components
def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def side_sign(side: str) -> int:
    return 1 if side == "BUY" else -1


def trigger_kind(side: str, family: str, lookback: int) -> str:
    """BREAKOUT family = the 20-session extreme; PULLBACK family = the previous session's high / low."""
    if family == "BREAKOUT":
        return {"BUY": "20D_HIGH", "SELL": "20D_LOW"}[side] if lookback == 20 else "OTHER"
    if family == "PULLBACK":
        return "PDH" if side == "BUY" else "PDL"
    return "OTHER"


def trigger_level(entry: float, side: str, buffer_pct: float) -> float:
    """The price that counts as 'crossed': the same entry buffer the idea engine uses (equity.entry_buffer_pct)."""
    return round(entry * (1 + side_sign(side) * buffer_pct / 100), 4)


def with_rr(levels: dict, basis: str) -> dict:
    """T-1522: the levels plus reward:risk on the gate's basis (risk.yaml entry.rr_basis) from the one helper, so a
    pick shows and is judged on the same figure as the idea card (`rr` and the target it used, `rr_used`)."""
    m = reward_risk.measure(levels.get("entry"), levels.get("stop"), levels.get("targets"), basis)
    return {**levels, "rr": m["value"], "rr_used": m["used"]}


def _rr_words(levels: dict) -> str:
    used = levels.get("rr_used")
    return f"reward:risk {levels['rr']:.2f} " + ("(mean of the targets)" if used == "blended" else f"to {used}")


def distance_atr_to(side: str, level: float, ltp: float | None, atr: float | None) -> float | None:
    if ltp is None or not atr:
        return None
    return round(max(0.0, side_sign(side) * (level - ltp)) / atr, 2)


def component_values(row: dict, live: dict, index: dict | None, cfg: dict) -> tuple[dict, list[str]]:
    """Each component 0..1 or None (unknown), plus the human reasons. Pure; rationale in docs/designs/T-324-picks.md."""
    c, why = cfg["comp"], []
    out: dict[str, float | None] = {}
    side, src = row["side"], row["src"]
    # (a) momentum: the existing daily-scan score
    scan_score = src.get("scan_score")
    out["momentum"] = None if scan_score is None else clamp(scan_score / c["momentum_full"])
    if scan_score is not None:
        why.append(f"daily-scan score {scan_score:g} (trend stack, RSI, relative strength, volume)")
    # (b) proximity: live distance in ATR when a live price exists, else the daily scan's distance
    dist = row.get("distance_atr")
    out["proximity"] = None if dist is None else clamp(1 - dist / c["proximity_cap_atr"])
    if dist is not None:
        why.append(f"{dist:.2f} ATR from the {row['trigger']['kind']} trigger {row['trigger']['level']:g}"
                   + ("" if live.get("ltp") is not None else " (as of the last close)"))
    # (c) relative volume, time of day (stocks in play)
    rv = live.get("rel_volume")
    out["rvol"] = None if rv is None else clamp((rv - c["rvol_zero"]) / (c["rvol_full"] - c["rvol_zero"]))
    if rv is not None:
        why.append(f"relative volume {rv:.1f}x at this time of day")
    # (d) market alignment: neutral when unknown
    chg = None if not index else index.get("change_pct")
    if chg is None:
        out["market"] = float(c["market_unknown"])
        why.append("index trend unknown: market alignment neutral")
    else:
        out["market"] = clamp(0.5 + 0.5 * side_sign(side) * chg / c["market_full_pct"])
        word = "agrees with" if side_sign(side) * chg > 0 else ("is flat against" if chg == 0 else "disagrees with")
        why.append(f"index {chg:+.2f}% vs previous close {word} the {side} side")
    # (e) reward:risk on the gate's basis
    rr = row["levels"].get("rr")
    out["rr"] = None if rr is None else clamp(rr / c["rr_full"])
    if rr is not None:
        why.append(_rr_words(row["levels"]))
    # (f) liquidity
    tv = src.get("turnover_cr")
    out["liquidity"] = None if not tv else clamp(tv / c["liquidity_full_cr"])
    if tv:
        why.append(f"average turnover {rupees(tv)} crore")
    # (g) volatility compression
    comp = src.get("compression")
    out["compression"] = None if comp is None else clamp(comp / c["compression_full"])
    if comp is not None and comp > 0:
        why.append(f"range contracted {comp * 100:.0f}% (5 vs 20 sessions) before the level")
    return out, why


def score_row(values: dict, cfg: dict) -> tuple[float, dict]:
    """(score 0..100, score_parts): each part is weight x component in points, None when unknown (never faked)."""
    parts, total = {}, 0.0
    for name in COMPONENTS:
        v = values.get(name)
        parts[name] = None if v is None else round(cfg["weights"][name] * v, 2)
        total += parts[name] or 0.0
    return round(total, 1), parts


# --------------------------------------------------------------------------------------------- sources
def build_source(scan_row: dict, side: str, member_name: str | None, bars: list, cfg: dict) -> dict | None:
    """Static facts of one candidate from the daily scan row (levels reused as scanned) and stored daily bars."""
    lv = scan_row.get("levels_if_triggered") or {}
    entry, stop, target = _num(lv.get("entry")), _num(lv.get("stop")), _num(lv.get("target"))
    # T375-F3: a share price (and so a stop level) of 0 or below is impossible: no source on it
    if entry is None or stop is None or entry <= 0 or stop <= 0 or side_sign(side) * (entry - stop) <= 0:
        return None
    atr = abs(entry - stop) / cfg["flash_stop_atr"] if cfg["flash_stop_atr"] else None
    turnover = compression = None
    if bars:
        last = bars[-20:]
        if len(last) >= 20:
            turnover = round(sum(b.close * b.volume for b in last) / len(last) / 1e7, 2)
        if len(bars) >= int(cfg["comp"]["compression_min_sessions"]):
            ranges = [b.high - b.low for b in bars[-20:]]
            long_mean, short_mean = sum(ranges) / len(ranges), sum(ranges[-5:]) / 5
            compression = round(max(0.0, 1 - short_mean / long_mean), 3) if long_mean > 0 else None
    return {
        "symbol": scan_row["symbol"], "name": scan_row.get("company") or scan_row["symbol"], "side": side,
        "family": scan_row.get("family"), "fno": bool(scan_row.get("fno")),
        "trigger": {"kind": trigger_kind(side, scan_row.get("family") or "", cfg["lookback"]), "level": entry},
        "levels": {"entry": entry, "stop": stop, "targets": [target, None, None]},
        "atr": None if atr is None else round(atr, 4),
        "scan_score": _num(scan_row.get("score")), "scan_distance_atr": _num(scan_row.get("distance_atr")),
        "scan_distance_pct": _num(scan_row.get("distance_pct")), "scan_rank": scan_row.get("rank"),
        "scan_reasons": list(scan_row.get("reasons") or [])[:3],
        "turnover_cr": turnover, "compression": compression,
        "contract_to_watch": scan_row.get("contract_to_watch"),
    }


def index_context(scanner: dict | None, cfg: dict) -> dict | None:
    for row in (scanner or {}).get("context") or []:
        if row.get("symbol") in cfg["index_symbols"]:
            return row
    return None




# --------------------------------------------------------------------------------------------- R-094 evidence
def wilson(successes: float, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score interval for a hit rate (95%)."""
    if not n or n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return [round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)]


def backtest_evidence(symbol: str, family: str | None, side: str, fno: bool, gate_mode: str | None,
                      lookup: Callable[..., dict] | None = None) -> dict:
    """The pick's backtest object, read from the jobs-written lookup view (shared.contracts.backtest_lookup, the
    same read the idea approval card shows). The stored backtest covers option idea families only: an equity-only setup
    is MISSING by construction (never faked). hit_rate = the stored T1 rate; mean R after costs is not stored (null)."""
    missing = dict(MISSING_BACKTEST)
    if not fno:
        return {**missing, "reason": "equity setups are not covered by the stored backtest (option families only)"}
    try:
        if lookup is None:
            from shared.contracts.backtest_lookup import backtest_for as lookup
        found = lookup(symbol, family, "CE" if side == "BUY" else "PE", "OPTION")
    except Exception as exc:   # evidence is optional: never break the board
        return {**missing, "reason": f"backtest lookup failed ({type(exc).__name__})"}
    if not isinstance(found, dict) or found.get("status") not in ("OK", "STALE") or not found.get("primary"):
        return {**missing, "reason": (found or {}).get("reason") if isinstance(found, dict) else missing["reason"]}
    layer = (found.get("layers") or {}).get(found["primary"]) or {}
    dev = (layer.get("symbol") or {}).get("development") or {}
    n, rate = dev.get("n"), dev.get("t1_rate")
    if not n:
        return missing
    window = f"{dev.get('from')} to {dev.get('to')}" if dev.get("from") else None
    hit = None if rate is None else round(float(rate), 3)
    # T-293 (additive): n, no-skill and break-even rates; stored stats from before T-293 carry no geometry, so the
    # block then says "not shown without a no-skill baseline" instead of inventing one.
    # (the lookup view's writer gives a legacy summary its baseline block from the one helper, backtest.baseline)
    block = dev.get("baseline") if isinstance(dev.get("baseline"), dict) else None
    return {"baseline": block, "verdict": None, "n": int(n), "hit_rate": hit, "hit_rate_ci": None if hit is None else wilson(hit * n, int(n)),
            "mean_r_after_costs": None, "window": window,
            "source": f"backtest.core stats {found['primary']} (development, generated {found.get('generated_at')})",
            "status": "SHADOW" if (gate_mode or "off") != "enforce" else "OK", "reason": found.get("reason")}


def ack_from_inbox(rows: list[dict]) -> dict:
    """Read-only: APPROVED / REJECTED from the latest decided inbox row of the idea; otherwise NONE. The inbox has no
    separate 'acknowledged' record, so ACKNOWLEDGED is never produced. Approval stays with the Orchestrator."""
    decided = [r for r in rows if r.get("status") in ("APPROVED", "REJECTED") and r.get("decided_at")]
    if not decided:
        return dict(NO_ACK)
    last = max(decided, key=lambda r: r["decided_at"])
    by = None
    for h in reversed(last.get("history") or []):
        if h.get("to") == last["status"]:
            by = h.get("by")
            break
    return {"state": last["status"], "at": last["decided_at"], "by": by}

# --------------------------------------------------------------------------------------------- the state machine
def new_state(session: str) -> dict:
    return {"session": session, "formed_at": None, "done_slots": [], "rows": {}, "events": []}


def row_key(symbol: str, side: str) -> str:
    return f"{symbol}|{side}"


def _iso(now: datetime) -> str:
    return now.astimezone(IST).replace(microsecond=0).isoformat()


def emit(state: dict, now: datetime, row: dict, event: str, price: float | None, detail: str) -> None:
    item = {"time": _iso(now), "symbol": row["symbol"], "side": row["side"], "event": event,
            "price": None if price is None else round(price, 2), "detail": detail}
    state["events"].append(item)
    state.setdefault("new_events", []).append(item)


def new_row(src: dict, now: datetime, basis: str) -> dict:
    return {"key": row_key(src["symbol"], src["side"]), "symbol": src["symbol"], "name": src["name"], "side": src["side"],
            "src": src, "trigger": dict(src["trigger"]),
            "levels": with_rr(src["levels"], basis),
            "instrument_token": None, "status": "WATCHING", "phase": "PRE", "listed": "MORE", "slot": None,
            "locked": False, "score": None, "score_parts": {}, "ltp": None, "change_pct": None, "distance_pct": None,
            "distance_atr": None, "rel_volume": None, "tags": [], "tick_age_s": None, "added_at": _iso(now),
            "triggered_at": None, "triggered_price": None, "outcome": None, "why": [], "blocked_by": [],
            "idea_id": None, "contract_to_watch": src.get("contract_to_watch"), "targets_hit": [], "cap_reached": False,
            "backtest": src.get("backtest") or MISSING_BACKTEST, "ack": dict(NO_ACK),
            "awaiting_confirmation": False, "scan_reasons": src.get("scan_reasons", [])}


def refresh_row(row: dict, live: dict, index: dict | None, cfg: dict) -> None:
    """Update display fields, blocks and the score of one row from its static source and the live data (any phase)."""
    src, side = row["src"], row["side"]
    # T-366 (X3): an unknown tick age is NOT fresh (fail closed): a pick cannot become TRIGGERED without a tick of known age.
    # T375-F4: a negative age (clock skew / corrupt feed) is not fresh either.
    age = live.get("tick_age_s")
    stale = live.get("ltp") is not None and not (isinstance(age, (int, float)) and not isinstance(age, bool)
                                                 and age == age and 0 <= age <= cfg["max_tick_age"])   # no quote at all: nothing to be stale
    usable = live.get("ltp") if not stale else None
    row["ltp"] = live.get("ltp")
    row["change_pct"] = live.get("change_pct")
    row["rel_volume"] = live.get("rel_volume")
    row["tags"] = list(live.get("tags") or [])
    row["tick_age_s"] = live.get("tick_age_s")
    if live.get("instrument_token") is not None:
        row["instrument_token"] = live["instrument_token"]
    level = row["levels"]["entry"]
    if row["phase"] == "PRE":
        if usable is not None:
            row["distance_pct"] = round(max(0.0, side_sign(side) * (level - usable)) / usable * 100, 2)
            row["distance_atr"] = distance_atr_to(side, level, usable, src.get("atr"))
        else:
            row["distance_pct"] = src.get("scan_distance_pct")
            row["distance_atr"] = src.get("scan_distance_atr")
    values, why = component_values(row, {**live, "ltp": usable}, index, cfg)
    if row["phase"] == "PRE":   # a started trade keeps the score it was picked with
        row["score"], row["score_parts"] = score_row(values, cfg)
        row["why"] = why
        missing = [k for k, v in row["score_parts"].items() if v is None]
        row["score_missing"] = missing
        if missing:   # committee finding: an unknown component must make the score visibly partial, never look complete
            row["why"] = row["why"] + [f"score is PARTIAL: unknown {', '.join(missing)} (counted as 0 points, not estimated)"]
    blocked = []
    if stale:
        blocked.append("STALE_QUOTE")
    rr = row["levels"].get("rr")
    if cfg["enforce_min_rr"] and (rr is None or rr < cfg["min_rr"]):
        blocked.append("RR_BELOW_MIN")
        if rr is not None:
            row["why"] = row["why"] + [f"{_rr_words(row['levels'])} is below the minimum {cfg['min_rr']:g}: shown, never picked"]
    if (row.get("backtest") or MISSING_BACKTEST).get("status") == "MISSING":
        blocked.append(NO_BACKTEST)   # informational: shown, never stops a pick (R-094)
    row["blocked_by"] = blocked
    row["_usable_ltp"] = usable


def _outcome(row: dict, result: str, price: float | None, now: datetime) -> dict:
    lv, side = row["levels"], row["side"]
    risk = abs(lv["entry"] - lv["stop"])
    r = None
    if price is not None and row["triggered_price"] is not None and risk > 0:
        r = round(side_sign(side) * (price - row["triggered_price"]) / risk, 2)
    return {"result": result, "r": r, "exit_price": None if price is None else round(price, 2), "exit_at": _iso(now),
            "targets_hit": list(row["targets_hit"])}


def _set_status(state: dict, now: datetime, row: dict, status: str, price: float | None, detail: str) -> None:
    if row["status"] != status:
        row["status"] = status
        emit(state, now, row, status, price, detail)


def triggered_count(state: dict) -> int:
    return sum(1 for r in state["rows"].values() if r["triggered_at"] and not r["cap_reached"])


def advance_row(state: dict, row: dict, live: dict, now: datetime, cfg: dict) -> None:
    """One lifecycle step from the live price (a stale / missing quote never moves a state, only the clock does)."""
    if row["phase"] == "DONE":
        return
    side, lv, s = row["side"], row["levels"], side_sign(row["side"])
    ltp, tnow = row.get("_usable_ltp"), now.astimezone(IST).time()
    level = trigger_level(lv["entry"], side, cfg["buffer_pct"])
    atr = row["src"].get("atr")
    if row["phase"] == "PRE":
        if tnow >= session_end_on(cfg, now.astimezone(IST).date()):
            row["phase"] = "DONE"
            _set_status(state, now, row, "EXPIRED", ltp, "session ended before the trigger")
            return
        if tnow >= cfg["last_entry"]:
            row["phase"] = "DONE"
            _set_status(state, now, row, "EXPIRED", ltp, f"past the last-entry time {cfg['last_entry'].strftime('%H:%M')}")
            return
        if ltp is None:
            return
        if s * (ltp - lv["stop"]) <= 0:
            row["phase"], row["locked"] = "DONE", False
            _set_status(state, now, row, "INVALID", ltp, f"price {ltp:g} breached the stop {lv['stop']:g} before the trigger")
            return
        if s * (ltp - level) >= 0:
            if atr and s * (ltp - level) / atr > cfg["max_gap_atr"]:
                row["phase"] = "DONE"
                _set_status(state, now, row, "INVALID", ltp,
                            f"EXTENDED: price {ltp:g} is more than {cfg['max_gap_atr']:g} ATR beyond the trigger (not chased)")
                return
            if cfg["confirm_on_close"]:
                closed = live.get("closed5")
                if closed is None or s * (closed - level) < 0:
                    row["awaiting_confirmation"] = True
                    _set_status(state, now, row, "NEAR", ltp, "beyond the level; waiting for a closed 5m bar beyond it")
                    return
            row["awaiting_confirmation"] = False
            already = triggered_count(state)
            row["triggered_at"], row["triggered_price"], row["phase"], row["locked"] = _iso(now), ltp, "OPEN", True
            how = "closed 5m bar" if cfg["confirm_on_close"] else "LTP"
            if already >= cfg["max_triggered"]:
                row["cap_reached"] = True
                _set_status(state, now, row, "CAP_REACHED", ltp,
                            f"crossed {level:g} ({how}) but {cfg['max_triggered']} picks already triggered today: tracked for evidence only")
            else:
                _set_status(state, now, row, "TRIGGERED", ltp, f"crossed {level:g} ({how})")
            row["_just_triggered"] = True
        else:
            row["awaiting_confirmation"] = False
            dist = distance_atr_to(side, lv["entry"], ltp, atr)
            if dist is None:
                return
            if row["status"] == "NEAR" and dist > cfg["near_atr"] * cfg["near_exit_factor"]:
                _set_status(state, now, row, "WATCHING", ltp, f"{dist:.2f} ATR from the level")
            elif row["status"] == "WATCHING" and dist <= cfg["near_atr"]:
                _set_status(state, now, row, "NEAR", ltp, f"{dist:.2f} ATR from the level")
            return
    # phase OPEN: follow the trade on the underlying
    if tnow >= session_end_on(cfg, now.astimezone(IST).date()):
        row["outcome"] = _outcome(row, "OPEN_AT_CLOSE", row.get("ltp"), now)
        row["phase"] = "DONE"
        emit(state, now, row, "SESSION_END", row.get("ltp"), f"still open at the close, R {row['outcome']['r']}")
        return
    if row["status"] == "TRIGGERED" and not row.pop("_just_triggered", False):
        _set_status(state, now, row, "ACTIVE", ltp, "trade being followed")
    row.pop("_just_triggered", None)
    if ltp is None:
        return
    if s * (ltp - lv["stop"]) <= 0:
        row["outcome"] = _outcome(row, "STOP", ltp, now)
        row["phase"] = "DONE"
        if row["cap_reached"]:
            emit(state, now, row, "STOP", ltp, f"stop {lv['stop']:g} hit, R {row['outcome']['r']} (evidence only)")
        else:
            _set_status(state, now, row, "STOP", ltp, f"stop {lv['stop']:g} hit, R {row['outcome']['r']}")
        return
    targets = lv["targets"]
    last = max((i for i, t in enumerate(targets) if t is not None), default=None)
    for i, t in enumerate(targets):
        if t is None or (i + 1) in row["targets_hit"] or s * (ltp - t) < 0:
            continue
        row["targets_hit"].append(i + 1)
        name = f"T{i + 1}"
        if i == last:
            row["outcome"] = _outcome(row, name, ltp, now)
            row["phase"] = "DONE"
        detail = f"target {t:g} reached" + (f", R {row['outcome']['r']}" if row["outcome"] else "")
        if row["cap_reached"]:
            emit(state, now, row, name, ltp, detail + " (evidence only)")
        else:
            _set_status(state, now, row, name, ltp, detail)


def _hard(row: dict) -> list[str]:
    """Blocks that keep a setup out of the picks (the missing-backtest flag is informational)."""
    return [b for b in row["blocked_by"] if b != NO_BACKTEST]


def _pickable(row: dict) -> bool:
    return row["status"] in PRE and row["phase"] == "PRE" and not _hard(row)


def _order(row: dict) -> tuple:
    return (-(row["score"] or 0.0), row["distance_atr"] if row["distance_atr"] is not None else 9e9, row["symbol"])


def slotting(state: dict, now: datetime, cfg: dict, session_started: bool) -> None:
    """Membership of the pick slots. Frozen unless: first formation, a pick became INVALID / EXPIRED (that slot refills
    at once), or a configured re-rank time has arrived. Triggered / active picks are locked and never move."""
    rows = [r for r in state["rows"].values() if r["listed"] != "GONE"]
    tnow = now.astimezone(IST).time()
    due = [t for t in cfg["rescore"] if t <= tnow and t.strftime("%H:%M") not in state["done_slots"]]
    first = state["formed_at"] is None
    if first:
        state["formed_at"] = _iso(now)
        state["done_slots"] = sorted({t.strftime("%H:%M") for t in cfg["rescore"] if t <= tnow})
        due = []
    rescore = bool(due)
    if rescore:
        state["done_slots"] = sorted(set(state["done_slots"]) | {t.strftime("%H:%M") for t in due})
        emit(state, now, {"symbol": "-", "side": "-"}, "RESCORE", None, f"scheduled re-rank {due[-1].strftime('%H:%M')}")
    picks = [r for r in rows if r["listed"] == "PICK"]
    vacated = False
    for r in picks:
        if r["status"] in ("INVALID", "EXPIRED") and not r["locked"]:
            r["listed"], r["slot"] = "MORE", None
            vacated = True
    picks = [r for r in picks if r["listed"] == "PICK"]
    if rescore:
        for r in list(picks):
            if not r["locked"] and (_hard(r) or r["status"] not in PRE):
                r["listed"], r["slot"] = "MORE", None
                emit(state, now, r, "DROPPED", r.get("ltp"), "left the picks at the re-rank: " + ", ".join(_hard(r) or [r["status"]]))
        picks = [r for r in picks if r["listed"] == "PICK"]
    if not (first or vacated or rescore):
        return
    held = {r["slot"] for r in picks}
    free = [n for n in range(1, cfg["max_picks"] + 1) if n not in held]
    challengers = sorted((r for r in rows if r["listed"] == "MORE" and _pickable(r)), key=_order)
    for slot in free:
        if not challengers:
            break
        c = challengers.pop(0)
        c["listed"], c["slot"] = "PICK", slot
        emit(state, now, c, "ADDED", c.get("ltp"), f"slot {slot}, score {c['score']}")
        picks.append(c)
    if rescore:   # hysteresis: swap only when a challenger beats the weakest unfilled incumbent by replace_margin
        while challengers:
            unfilled = sorted((p for p in picks if not p["locked"] and p["phase"] == "PRE"), key=_order)
            if not unfilled:
                break
            weakest, best = unfilled[-1], challengers[0]
            if (best["score"] or 0) <= (weakest["score"] or 0) + cfg["replace_margin"]:
                break
            challengers.pop(0)
            weakest["listed"], slot = "MORE", weakest["slot"]
            weakest["slot"] = None
            best["listed"], best["slot"] = "PICK", slot
            emit(state, now, weakest, "REPLACED", weakest.get("ltp"),
                 f"{best['symbol']} scores {best['score']} vs {weakest['score']} (margin {cfg['replace_margin']:g})")
            emit(state, now, best, "ADDED", best.get("ltp"), f"slot {slot}, replaced {weakest['symbol']}")
            picks = [p for p in picks if p is not weakest] + [best]
    if first or rescore:   # re-rank the unfilled picks into the slot numbers locked picks do not hold
        locked_slots = {p["slot"] for p in picks if p["locked"]}
        pool = [n for n in range(1, cfg["max_picks"] + 1) if n not in locked_slots]
        for n, p in zip(pool, sorted((p for p in picks if not p["locked"]), key=_order)):
            p["slot"] = n


def step(state: dict, sources: dict[tuple, dict], excluded: dict[tuple, str], live: dict[str, dict],
         index: dict | None, now: datetime, cfg: dict) -> None:
    """One evaluation. ``sources``: (symbol, side) -> static candidate; ``excluded``: (symbol, side) -> reason it was
    left out this time (F&O ban, invalidated, extended); ``live``: symbol -> live fields."""
    state["new_events"] = []
    rows = state["rows"]
    for (symbol, side), src in sources.items():
        key = row_key(symbol, side)
        if key not in rows:
            rows[key] = new_row(src, now, cfg["rr_basis"])
            emit(state, now, rows[key], "CANDIDATE", None, f"score pending, trigger {src['trigger']['kind']} {src['trigger']['level']:g}")
        elif rows[key]["phase"] == "PRE" and not rows[key]["locked"]:
            r = rows[key]
            r["src"], r["trigger"], r["contract_to_watch"] = src, dict(src["trigger"]), src.get("contract_to_watch")
            r["levels"] = with_rr(src["levels"], cfg["rr_basis"])
            if r["listed"] == "GONE":
                r["listed"] = "MORE"
    for (symbol, side), reason in excluded.items():
        r = rows.get(row_key(symbol, side))
        if r and r["phase"] == "PRE" and not r["locked"] and r["listed"] != "GONE":
            if reason.startswith("INVALID"):
                r["phase"] = "DONE"
                _set_status(state, now, r, "INVALID", r.get("ltp"), reason)
            else:
                r["listed"], r["slot"] = "GONE", None
                emit(state, now, r, "DROPPED", r.get("ltp"), reason)
    for r in rows.values():
        if r["listed"] == "GONE":
            continue
        lv = live.get(r["symbol"]) or {}
        refresh_row(r, lv, index, cfg)
        advance_row(state, r, lv, now, cfg)
    slotting(state, now, cfg, True)
    state["events"] = state["events"][-200:]


# --------------------------------------------------------------------------------------------- the public view
def public_row(row: dict, rank: int | None) -> dict:
    return {
        "rank": rank, "slot": row["slot"], "symbol": row["symbol"], "name": row["name"], "side": row["side"],
        "instrument_token": row["instrument_token"], "status": row["status"], "locked": row["locked"],
        "score": row["score"], "score_parts": row["score_parts"], "trigger": row["trigger"],
        "levels": {"entry": row["levels"]["entry"], "stop": row["levels"]["stop"], "targets": row["levels"]["targets"],
                   "rr": row["levels"].get("rr"), "rr_used": row["levels"].get("rr_used")},
        "ltp": row["ltp"], "change_pct": row["change_pct"], "distance_pct": row["distance_pct"],
        "distance_atr": row["distance_atr"], "rel_volume": row["rel_volume"], "tags": row["tags"],
        "added_at": row["added_at"], "triggered_at": row["triggered_at"], "triggered_price": row["triggered_price"],
        "outcome": row["outcome"], "score_is_partial": bool(row.get("score_missing")),
        "score_missing": list(row.get("score_missing") or []), "why": row["why"], "blocked_by": row["blocked_by"], "idea_id": row["idea_id"],
        "contract_to_watch": row["contract_to_watch"], "tick_age_s": row["tick_age_s"],
        "backtest": row.get("backtest") or MISSING_BACKTEST, "ack": row.get("ack") or NO_ACK,
        "awaiting_confirmation": row.get("awaiting_confirmation", False),
    }


def build_view(state: dict, cfg: dict, *, now: datetime, session_open: bool, engine: str, notes: list[str]) -> dict:
    rows = [r for r in state["rows"].values() if r["listed"] != "GONE"]
    picks = sorted((r for r in rows if r["listed"] == "PICK"), key=lambda r: (r["slot"] or 99, r["symbol"]))
    more = sorted((r for r in rows if r["listed"] == "MORE"), key=_order)[:cfg["more_max"]]
    events = [{k: e[k] for k in ("time", "symbol", "event", "price", "detail")} for e in reversed(state["events"][-50:])]
    return {
        "as_of": _iso(now), "session_open": session_open, "mode": "LIVE",
        "rules": {"max_picks": cfg["max_picks"], "max_triggered_per_day": cfg["max_triggered"],
                  "rescore_times_ist": [t.strftime("%H:%M") for t in cfg["rescore"]], "near_atr": cfg["near_atr"],
                  "min_rr": cfg["min_rr"], "confirm_on_close": cfg["confirm_on_close"],
                  "note": "max_triggered_per_day limits how many underlying breaks are tracked as evidence; it limits no "
                          "trade (D-006: no trades-per-day limit gates anything; personal limits are advisory)"},
        "counts": {"watching": sum(1 for r in picks if r["status"] == "WATCHING"),
                   "near": sum(1 for r in picks if r["status"] == "NEAR"),
                   "triggered_today": triggered_count(state), "cap": cfg["max_triggered"], "candidates": len(rows)},
        "engine": engine,
        "picks": [public_row(r, i + 1) for i, r in enumerate(picks)],
        "more": [public_row(r, None) for r in more],
        "events": events, "notes": notes,
    }


# --------------------------------------------------------------------------------------------- persistence
class PicksStore:
    """SQLite persistence in the orchestrator database through the idea store's connect() (WAL + busy_timeout)."""

    STAMP_TTL_S = 300   # T-458: the code/config stamp is recomputed at most every 5 minutes (it hashes config files)

    def __init__(self, live) -> None:
        self.live = live
        self._stamp: tuple[float, dict] | None = None

    def initialize(self) -> None:
        with self.live.connect() as conn:
            conn.executescript(_SCHEMA)
            for table in ("picks_rows", "picks_events"):   # T-458 (audit P-001, T-365): additive provenance columns
                columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                for name in ("code_commit", "config_id"):
                    if name not in columns:
                        try:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
                        except Exception as exc:   # another process added it between the check and the ALTER
                            if "duplicate column" not in str(exc).lower():
                                raise

    def provenance(self) -> dict:
        """The code/config that wrote the row LAST (an update re-stamps it); never raises."""
        now = clk.monotonic()
        if self._stamp is None or now - self._stamp[0] > self.STAMP_TTL_S:
            try:
                from shared.observability import provenance
                self._stamp = (now, provenance.stamp("PICKS"))
            except Exception:  # noqa: BLE001 - a missing stamp must never stop a save
                self._stamp = (now, {"code_commit": "unknown", "config_id": "unknown"})
        return self._stamp[1]

    def load(self, session: str) -> dict:
        state = new_state(session)
        import sqlite3
        try:
            return self._load(state, session)
        except sqlite3.OperationalError as exc:   # T-948: tables are made at startup; none yet = nothing stored
            if "no such table" not in str(exc):
                raise
            return state

    def _load(self, state: dict, session: str) -> dict:
        with self.live.connect() as conn:
            meta = conn.execute("SELECT formed_at, done_slots_json FROM picks_sessions WHERE session=?", (session,)).fetchone()
            if meta:
                state["formed_at"], state["done_slots"] = meta["formed_at"], json.loads(meta["done_slots_json"])
            for r in conn.execute("SELECT row_json FROM picks_rows WHERE session=?", (session,)):
                row = json.loads(r["row_json"])
                state["rows"][row["key"]] = row
            events = conn.execute("SELECT at, symbol, side, event, price, detail FROM picks_events WHERE session=? "
                                  "ORDER BY event_id DESC LIMIT 200", (session,)).fetchall()
        state["events"] = [{"time": e["at"], "symbol": e["symbol"], "side": e["side"], "event": e["event"],
                            "price": e["price"], "detail": e["detail"]} for e in reversed(events)]
        return state

    def save(self, state: dict, now: datetime) -> None:
        stamp = now.astimezone(timezone.utc).isoformat()
        prov = self.provenance()
        commit, config_id = prov.get("code_commit"), prov.get("config_id")
        with self.live.connect() as conn:
            conn.execute("INSERT INTO picks_sessions(session, formed_at, done_slots_json, updated_at) VALUES (?,?,?,?) "
                         "ON CONFLICT(session) DO UPDATE SET formed_at=excluded.formed_at, "
                         "done_slots_json=excluded.done_slots_json, updated_at=excluded.updated_at",
                         (state["session"], state["formed_at"], json.dumps(state["done_slots"]), stamp))
            for row in state["rows"].values():
                stored = {k: v for k, v in row.items() if not k.startswith("_")}
                out = row.get("outcome") or {}
                conn.execute(
                    "INSERT INTO picks_rows(session, symbol, side, listed, slot, status, score, triggered_at, triggered_price,"
                    " outcome_result, outcome_r, idea_id, row_json, updated_at, code_commit, config_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(session, symbol, side) DO UPDATE SET listed=excluded.listed, slot=excluded.slot,"
                    " status=excluded.status, score=excluded.score, triggered_at=excluded.triggered_at,"
                    " triggered_price=excluded.triggered_price, outcome_result=excluded.outcome_result,"
                    " outcome_r=excluded.outcome_r, idea_id=excluded.idea_id, row_json=excluded.row_json,"
                    " updated_at=excluded.updated_at, code_commit=excluded.code_commit, config_id=excluded.config_id",
                    (state["session"], row["symbol"], row["side"], row["listed"], row["slot"], row["status"], row["score"],
                     row["triggered_at"], row["triggered_price"], out.get("result"), out.get("r"), row["idea_id"],
                     json.dumps(stored, default=str), stamp, commit, config_id))
            for e in state.get("new_events") or []:
                conn.execute("INSERT INTO picks_events(session, symbol, side, at, event, price, detail, code_commit, config_id)"
                             " VALUES (?,?,?,?,?,?,?,?,?)",
                             (state["session"], e["symbol"], e["side"], e["time"], e["event"], e["price"], e["detail"],
                              commit, config_id))
        state["new_events"] = []


# --------------------------------------------------------------------------------------------- the service
Fetch = Callable[[str], Awaitable[tuple[int, Any] | None]]


def _live_from(row: dict) -> dict:
    return {k: row.get(k) for k in ("ltp", "change_pct", "rel_volume", "tags", "tick_age_s", "instrument_token")}


def _quiet_hit(evaluated: datetime | None, now: datetime) -> bool:
    """G6 #4 (time-awareness audit, owner 24 Oct 2026): while the market is quiet (shared.session.quiet_since) a board
    evaluated after the close on the same IST day stays the answer: no price, scan or tick can change until the next
    pre-open, so no /scanner or /indicators read is made (old: up to 15 /indicators calls every 15 s from 15:15 to
    midnight, ~3,600 engine reads an hour). A new IST day evaluates once (the board's session changes)."""
    if evaluated is None:
        return False
    import shared.session
    since = shared.session.quiet_since(now)
    return since is not None and evaluated >= since and evaluated.astimezone(IST).date() == now.astimezone(IST).date()


class PicksService:
    def __init__(self, live, ideas_service=None, *, picks_path: Path | None = None, risk_path: Path | None = None,
                 ideas_path: Path | None = None, engine_url: str | None = None,
                 now: Callable[[], datetime] | None = None, fetch: Fetch | None = None) -> None:
        self.live, self.ideas_service = live, ideas_service
        self.store = PicksStore(live)
        self.paths = (picks_path, risk_path, ideas_path)
        self.engine_url = engine_url
        self.clock = now or clk.now
        self.fetch = fetch or self._http_fetch
        self.lock = asyncio.Lock()
        self.state: dict | None = None
        self.cached: dict | None = None
        self.cached_at: float = 0.0
        self.projected: dict | None = None   # T-948: a read's evaluation (saved nowhere), cached like the worker's
        self.projected_at: float = 0.0
        self.cached_now: datetime | None = None      # G6 #4: clock time the cached / projected board was evaluated
        self.projected_now: datetime | None = None
        self.ready = False
        self.backtest_lookup = None   # tests inject; default = shared.contracts.backtest_lookup.backtest_for

    def initialize(self) -> None:
        """T-948: create the picks tables at Orchestrator startup (api.py lifespan), never on a GET."""
        self.store.initialize()
        self.ready = True

    # -- engine access (loopback GET, same endpoints as signal_router's scanner / indicators proxies)
    def _base(self) -> str:
        from ideas.loopback_url import require_loopback   # loopback engine only (SSRF guard, parsed host)
        return require_loopback(self.engine_url or os.environ.get(ENGINE_URL_ENV), "http://127.0.0.1:8005", ENGINE_URL_ENV)

    async def _http_fetch(self, path: str):
        import httpx
        from ideas.loopback_url import service_client, within

        async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
            async with service_client(self._timeout) as client:
                reply = await client.get(f"{self._base()}{path}")
                return reply.status_code, reply.json()
        try:
            return await within(call(), self._timeout)
        except (httpx.HTTPError, ValueError, asyncio.TimeoutError):
            return None

    _timeout = 3.0

    # -- reads that touch SQLite (run in a thread)
    def _read_sources(self, cfg: dict, today) -> tuple[dict, dict, dict, list[str]]:
        notes: list[str] = []
        scan = self.live.latest_scan()
        sources: dict[tuple, dict] = {}
        excluded: dict[tuple, str] = {}
        if not scan:
            notes.append("No daily scan stored yet: no candidates.")
            return sources, excluded, {}, notes
        notes.append(f"Candidates come from the daily scan of {scan.get('as_of')} (top setups per side, same source as /ideas/top).")
        # F&O ban: stock derivatives only (ideas/ban_gate.py). A list not loaded for today is unknown: F&O stocks are
        # left out with the approval gate's wording (fail closed), never treated as "not banned".
        # On a day the VERIFIED calendar says is not a trading day no new position can be taken, and NSE publishes no
        # list for it, so the gate is not applicable. An unreadable / unverified calendar (None) counts as a trading
        # day: the gate applies (fail closed).
        trading, _note = ban_gate.trading_day(today)
        ban = ban_gate.status(getattr(self.ideas_service, "ban_list", None), today) if trading is not False else None
        if trading is False:
            notes.append(f"F&O ban list: not applicable on {today.isoformat()} (not a trading day per the verified "
                         f"market calendar; no new position can be taken).")
        indices = ban_gate.index_underlyings()
        if ban is not None and not ban["loaded"]:
            notes.append(ban_gate.unknown_reason(ban["date"]) + ": F&O stocks are left out until it is loaded.")
        elif ban is not None and ban.get("basis") == ban_gate.BASIS_PREVIOUS_DAY:
            # user 9 Oct 2026: today's list missing -> the previous trading day's list is used, and said so
            notes.append(f"F&O ban: using the {ban['label']}.")
        from ideas.ideas import cash_short
        sell_ok = cash_short.sell_offered()
        if not sell_ok and scan.get("sell"):   # T-871: the Equity section (picks included) is BUY only
            notes.append("Stock SELL setups are not picked: the Equity section is BUY only (no naked short selling).")
        for side, rows in (("BUY", scan.get("buy") or []), ("SELL", (scan.get("sell") or []) if sell_ok else [])):
            for scan_row in rows:
                symbol = scan_row.get("symbol")
                if not symbol:
                    continue
                block = ban_gate.new_entry_block(ban, symbol, indices) if scan_row.get("fno") else None
                if block:
                    excluded[(symbol, side)] = "F&O ban list" if symbol.upper() in ban["symbols"] else block
                    continue
                src = build_source(scan_row, side, scan_row.get("company"), self.live.daily_bars(symbol), cfg)
                if src is None:
                    excluded[(symbol, side)] = "levels incomplete"
                    continue
                src["backtest"] = backtest_evidence(symbol, src["family"], side, src["fno"], cfg.get("gate_mode"), self.backtest_lookup)
                sources[(symbol, side)] = src
        return sources, excluded, scan, notes

    def _link_ideas(self, state: dict) -> None:
        """Link idea_id for triggered picks from the idea the existing pipeline created (never create one here)."""
        wanted = [r for r in state["rows"].values() if r["triggered_at"] and not r["idea_id"]]
        if wanted:
            for idea in self.live.ideas(limit=500, session=state["session"], events="none"):
                if idea.get("kind") == "OPTION":
                    continue
                for r in wanted:
                    if not r["idea_id"] and idea.get("symbol") == r["symbol"] and idea.get("side") == r["side"]:
                        r["idea_id"] = idea.get("idea_id")
        for r in state["rows"].values():   # R-094: read-only ack from the idea's inbox rows (decided by the person)
            if not r["idea_id"]:
                continue
            try:
                idea = self.live.idea(r["idea_id"], events="compact") or {}
                ids = [e["event_id"] for e in idea.get("events") or [] if e.get("event_id")]
                rows = list(self.live.inbox.get_many(ids).values()) if ids else []
                r["ack"] = ack_from_inbox(rows)
            except Exception:
                _log.warning("picks_ack_read_failed", exc_info=True)

    def _persist(self, state: dict, now: datetime) -> None:
        self._link_ideas(state)
        self.store.save(state, now)

    def _disabled(self, exc: Exception) -> dict:
        return {"as_of": _iso(self.clock()), "session_open": False, "mode": "LIVE", "rules": {}, "counts": {},
                "engine": "UNREACHABLE", "picks": [], "more": [], "events": [],
                "notes": [f"picks.yaml / risk.yaml / ideas.yaml unreadable: {exc}. The board is disabled (fail closed)."]}

    async def view(self) -> dict:
        """T-948: the GET path (/picks, /premarket-plan). Never writes: the worker's latest board while fresh, else the
        same evaluation run on a copy of the board state and saved nowhere (the worker stores the board)."""
        loop = asyncio.get_running_loop()
        try:
            cfg = load_config(*self.paths)
        except PicksConfigError as exc:
            return self._disabled(exc)
        def fresh() -> dict | None:
            now = self.clock()
            for body, at, evaluated in ((self.cached, self.cached_at, self.cached_now),
                                        (self.projected, self.projected_at, self.projected_now)):
                if body and (loop.time() - at < cfg["evaluate_seconds"] or _quiet_hit(evaluated, now)):
                    return body
            return None
        body = fresh()
        if body is not None:
            return body
        # T-2097 (live 29 Oct in session: picks p95 2.4 s): the worker sleeps evaluate_seconds AFTER its evaluation, so
        # its board turns stale exactly when its next evaluation starts, and a read during that evaluation waited for
        # the lock (the worker's whole evaluation) and then ran a second full evaluation of its own: twice the engine
        # reads, twice the wait. An evaluation already running (the worker's, or another read's) now answers it: the
        # read waits for it and serves the board it stores, as fresh as an evaluation of its own would be.
        if self.lock.locked():
            async with self.lock:
                pass
            body = fresh()
            if body is not None:
                return body
        return await self.evaluate(force=True, persist=False)

    # -- one evaluation
    async def evaluate(self, force: bool = False, persist: bool = True) -> dict:
        """One board evaluation. ``persist`` (the worker and direct callers) saves the board; ``persist=False`` (view(),
        T-948) evaluates a copy of the state and writes nothing."""
        import copy
        loop = asyncio.get_running_loop()
        async with self.lock:
            try:
                cfg = load_config(*self.paths)
            except PicksConfigError as exc:
                return self._disabled(exc)
            now = self.clock()
            if not force and self.cached and (loop.time() - self.cached_at < cfg["evaluate_seconds"]
                                              or _quiet_hit(self.cached_now, now)):
                return self.cached
            self._timeout = cfg["engine_timeout"]
            local = now.astimezone(IST)
            session = local.date().isoformat()
            if persist:
                if not self.ready:
                    await asyncio.to_thread(self.store.initialize)
                    self.ready = True
                if self.state is None or self.state["session"] != session:
                    self.state = await asyncio.to_thread(self.store.load, session)
                state = self.state
            elif self.state is not None and self.state["session"] == session:
                state = copy.deepcopy(self.state)   # a read never changes the worker's state
            else:
                state = await asyncio.to_thread(self.store.load, session)
            # T-1641: the one trading-day answer (shared.session): a weekday holiday is not a session, a served
            # special session (Muhurat Sun 8 Nov 2026) is; UNKNOWN / pending days are not (fail closed)
            from ideas.session import MarketSessionEngine
            weekday = bool(MarketSessionEngine().is_market_open_today(local.date()))
            end = session_end_on(cfg, local.date())
            after_end = local.time() >= end
            notes: list[str] = []
            from shared import collector_state
            # T-3520: while the collector rests for the night it is not asked (the board says so, nothing changes)
            rests = collector_state.resting(now, reader="ideas.picks")
            scanner_reply = None if rests else await self.fetch("/scanner")
            scanner = scanner_reply[1] if scanner_reply and scanner_reply[0] == 200 and isinstance(scanner_reply[1], dict) else None
            engine = "RESTING" if rests else "UNREACHABLE" if scanner is None else ("STALE" if scanner.get("stale") else "OK")
            session_open = bool(scanner.get("session_open")) if scanner and engine == "OK" else (
                weekday and (session_open_on(local.date()) or dtime.max) <= local.time() < end)
            sources: dict = {}
            excluded: dict = {}
            if weekday and not (after_end and state["formed_at"] is None):
                sources, excluded, _scan, notes = await asyncio.to_thread(self._read_sources, cfg, local.date())
            elif not weekday:
                notes.append("No session today (weekend or exchange holiday): no board is formed.")
            else:
                notes.append("Session ended before a board was formed today.")
            live: dict[str, dict] = {}
            symbols = {s for s, _ in sources} | {r["symbol"] for r in state["rows"].values()}
            if engine in ("OK", "STALE") and scanner:
                for row in (scanner.get("rising") or []) + (scanner.get("falling") or []):
                    if row.get("symbol") in symbols:
                        live[row["symbol"]] = _live_from(row)
            if engine in ("OK", "STALE") and scanner:
                # The scanner is a whole-engine readiness view. A websocket gap can make that view stale while
                # candidate instruments are already ticking again. Refresh those candidates individually so the
                # board recovers without waiting for every symbol/gap to clear. Per-symbol tick age remains the
                # gate for using a price (refresh_row fails closed when age is missing or too old).
                await self._lookups(cfg, state, sources, symbols, live, refresh=engine == "STALE")
            if engine == "STALE":
                notes.append("data collector scanner is stale; current candidate prices are checked per symbol. "
                             "Missing or aged quotes remain unavailable and cannot trigger a pick.")
            elif engine == "UNREACHABLE":
                notes.append("data collector is unreachable: live price, relative volume, tags and tick age are unavailable; "
                             "picks use the daily-scan fields only and no state changes from live prices.")
                live = {}
            elif engine == "RESTING":
                notes.append("data collector resting until the morning start: picks use the daily-scan fields only and "
                             "no state changes from live prices.")
                live = {}
            index = index_context(scanner, cfg) if engine == "OK" else None
            # an unusable live price makes a candidate "extended"/"invalid" before it is ever listed
            for key, src in list(sources.items()):
                lv = live.get(key[0]) or {}
                px = lv.get("ltp")
                if px is not None and key_row_missing(state, key):
                    s = side_sign(key[1])
                    if s * (px - src["levels"]["stop"]) <= 0:
                        excluded[key] = "INVALID: price already beyond the stop"
                        del sources[key]
                    elif src.get("atr") and s * (px - trigger_level(src["levels"]["entry"], key[1], cfg["buffer_pct"])) / src["atr"] > cfg["max_gap_atr"]:
                        excluded[key] = "INVALID: price already extended beyond the trigger"
                        del sources[key]
            if weekday:
                step(state, sources, {k: v for k, v in excluded.items()}, live, index, now, cfg)
            blocked = sum(1 for r in state["rows"].values() if "RR_BELOW_MIN" in r["blocked_by"] and r["listed"] != "GONE")
            if blocked:
                notes.append(f"{blocked} setup(s) are below the minimum reward:risk {cfg['min_rr']:g} on the {cfg['rr_basis']} basis "
                             "(levels reused from the idea engine unchanged): shown, never picked.")
            gone = [f"{s} ({r})" for (s, _), r in excluded.items()]
            if gone:
                notes.append("Left out: " + ", ".join(gone[:10]))
            if persist:
                await asyncio.to_thread(self._persist, state, now)
            else:
                await asyncio.to_thread(self._link_ideas, state)   # read-only links; saved by the worker's pass
            view = build_view(state, cfg, now=now, session_open=session_open, engine=engine, notes=notes)
            if persist:
                self.cached, self.cached_at, self.cached_now = view, loop.time(), now
            else:
                self.projected, self.projected_at, self.projected_now = view, loop.time(), now
            return view

    async def _lookups(self, cfg: dict, state: dict, sources: dict, symbols: set, live: dict, *, refresh: bool = False) -> None:
        """/indicators for rows missing from the scanner's top lists (ltp, tags) and for closed-bar confirmation."""
        budget = cfg["lookups_max"]
        levels = {}
        for r in state["rows"].values():
            levels[r["symbol"]] = (r["side"], r["levels"]["entry"], r["phase"] == "PRE")
        for (symbol, side), src in sources.items():
            levels.setdefault(symbol, (side, src["levels"]["entry"], True))
        wanted: list[str] = []
        for symbol in sorted(symbols):
            if budget <= 0:
                break
            side, entry, pre = levels.get(symbol, ("BUY", None, False))
            have = live.get(symbol)
            ltp = have.get("ltp") if have else None
            beyond = ltp is not None and entry is not None and side_sign(side) * (ltp - entry) >= 0
            if have is not None and not refresh and not (cfg["confirm_on_close"] and pre and beyond):
                continue
            wanted.append(symbol)
            budget -= 1
        # T-2097: the lookups (at most indicator_lookups_max) run together instead of one after another, so an
        # evaluation waits for the slowest engine answer, not their sum. Which symbols are asked and how each answer
        # lands are unchanged: a symbol's decision reads only its own live row, and the answers apply in symbol order.
        replies = await asyncio.gather(*(self.fetch(f"/indicators/{quote(symbol, safe='')}") for symbol in wanted))
        for symbol, reply in zip(wanted, replies):
            if not reply or reply[0] != 200 or not isinstance(reply[1], dict):
                continue
            price = reply[1].get("price") or {}
            fields = {"ltp": price.get("ltp"), "change_pct": price.get("change_pct"), "rel_volume": None,
                      "tags": price.get("tags") or [], "tick_age_s": price.get("tick_age_s"),
                      "instrument_token": reply[1].get("instrument_token")}
            if refresh:
                live[symbol] = fields
            else:
                live.setdefault(symbol, fields)
            live[symbol]["closed5"] = ((reply[1].get("tf") or {}).get("5m") or {}).get("close")

    async def worker(self, sleep=None) -> None:
        """Supervised loop: evaluate on the configured interval, only around the trading day (reads also evaluate).
        ``sleep`` (T-261) lets the supervisor beat while the loop waits; default ``asyncio.sleep``."""
        sleep = sleep or clk.sleep
        while True:
            interval = 15.0
            try:
                view = await self.evaluate()
                interval = float((view.get("rules") or {}).get("evaluate_seconds") or 0) or self._interval()
            except Exception:   # supervisor logs and restarts on a raise; a bad cycle should not end the worker
                _log.warning("picks_evaluate_failed", exc_info=True)
            await sleep(interval)

    def _interval(self) -> float:
        try:
            return load_config(*self.paths)["evaluate_seconds"]
        except PicksConfigError:
            return 30.0


def key_row_missing(state: dict, key: tuple) -> bool:
    return row_key(*key) not in state["rows"]
