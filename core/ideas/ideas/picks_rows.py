"""Today's picks: the day's board as a state machine (T-325 selection, T-326 tracking). Pure functions over one
session's state: a row is created and refreshed from its source, follows its lifecycle from WATCHING to its outcome on
the live price, is slotted into the board at the configured re-rank times, and the board is rendered as the public view.
Split out of picks.py (17 Nov 2026, one role per module). DECISION SUPPORT ONLY."""
from __future__ import annotations

from datetime import datetime

from shared.session import IST
from ideas.ideas.picks_config import session_end_on
from ideas.ideas.picks_scoring import (MISSING_BACKTEST, NO_ACK, NO_BACKTEST, _rr_words, component_values,
                                       distance_atr_to, score_row, side_sign, trigger_level, with_rr)


PRE = ("WATCHING", "NEAR")
OPEN_STATUSES = ("TRIGGERED", "ACTIVE", "T1", "T2", "T3")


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


def key_row_missing(state: dict, key: tuple) -> bool:
    return row_key(*key) not in state["rows"]
