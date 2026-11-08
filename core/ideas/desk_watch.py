"""Desk watch (user 9 Oct 2026): a stable NIFTY bias. READ-ONLY, presentation.

* The NIFTY bias is CONTEXT, NOT A SIGNAL. It is the NIFTY context direction (decision["nifty_context"] summary.bias)
  with HYSTERESIS so it does not flip on noise. Nothing here approves, ranks, gates, sizes, orders or sounds anything.
* Hysteresis (pure, ``stable_bias``): one reading per closed 5-minute bucket (the last decision cycle's context in that
  bucket; the context is computed from closed Kite 5-minute bars). The shown side changes only when the new side is
  read on ``confirm_bars`` consecutive buckets AND, for calls / puts, the close has moved at least ``band_atr`` x
  ATR(5m, 14) (Wilder; the context's levels.atr_5m) beyond the close at which the shown side was set. "No clear side"
  needs the bars only. A reading whose data-integrity status is not PASS breaks a confirmation run (fail closed: an
  unverified bar never confirms a flip). Constants in config/alerts.yaml ``desk_watch`` (UNCALIBRATED).
T-3266: the staged rule's contract, its truth / Insight / risk checks and the "why no index idea" line went with the
staged lane.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

from config_cache import load_yaml
from ideas.clock import IST, ist_hhmm   # the one IST zone (was a second fixed-offset constant here)
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "alerts.yaml"
CALLS, PUTS, NONE = "CALLS", "PUTS", "NONE"
SIDE_WORDS = {CALLS: "calls side", PUTS: "puts side", NONE: "no clear side"}
UNAVAILABLE = "UNAVAILABLE"
BIAS_WHY = ("Context, not a signal: alerts come from the idea rules. The side is the NIFTY context direction and "
            "changes only on a confirmed move")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULTS = {"nifty_bias": {"confirm_bars": 3, "band_atr": 1.0, "bar_minutes": 5},
            "watchlist": {"show_from": "08:00", "max_rows": 12}}



def _real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def load_config(path: Path | None = None) -> dict:
    """alerts.yaml ``desk_watch`` validated; ``valid`` False with the reason (the defaults are then NOT used: the bias
    is UNAVAILABLE, so a config error never shows a side computed from guessed constants)."""
    out = {"valid": False, "reason": None, "source": "config/alerts.yaml desk_watch (UNCALIBRATED)"}
    try:
        raw = (load_yaml(path or CONFIG_PATH) or {}).get("desk_watch")   # T-1515: parsed once per file content
    except (OSError, yaml.YAMLError) as exc:
        out["reason"] = f"alerts.yaml unreadable ({type(exc).__name__})"
        return out
    if not isinstance(raw, dict):
        out["reason"] = "alerts.yaml desk_watch block missing"
        return out
    problems = []
    try:
        bias, watch = raw["nifty_bias"], raw["watchlist"]
        cfg = {"confirm_bars": bias["confirm_bars"], "band_atr": bias["band_atr"], "bar_minutes": bias["bar_minutes"],
               "show_from": watch["show_from"],
               "max_rows": watch["max_rows"]}
    except (KeyError, TypeError) as exc:
        out["reason"] = f"alerts.yaml desk_watch incomplete ({exc!r})"
        return out
    for key in ("confirm_bars", "bar_minutes", "max_rows"):
        if not (isinstance(cfg[key], int) and not isinstance(cfg[key], bool) and cfg[key] >= 1):
            problems.append(f"{key} must be a whole number >= 1")
    if not (_real(cfg["band_atr"]) and cfg["band_atr"] >= 0):
        problems.append("band_atr must be a number >= 0")
    if not (isinstance(cfg["show_from"], str) and HHMM.match(cfg["show_from"])):
        problems.append("watchlist.show_from must be HH:MM IST")
    if problems:
        out["reason"] = "; ".join(problems)
        return out
    out.update(cfg, valid=True)
    return out


# ── readings + hysteresis (pure) ─────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Reading:
    at: datetime          # bucket end (the closed 5-minute bar the reading stands for)
    side: str             # CALLS | PUTS | NONE
    close: float | None
    atr: float | None
    ok: bool              # data-integrity PASS
    as_of: datetime


def side_of(bias: Any) -> str:
    return {"BULLISH": CALLS, "BEARISH": PUTS}.get(str(bias or "").upper(), NONE)


def reading_from_context(context: Any, bar_minutes: int) -> Reading | None:
    if not isinstance(context, dict):
        return None
    as_of = _parse(context.get("as_of"))
    if as_of is None:
        return None
    summary, levels = context.get("summary") or {}, context.get("levels") or {}
    minute = (as_of.minute // bar_minutes) * bar_minutes
    start = as_of.replace(minute=minute, second=0, microsecond=0)
    close, atr = summary.get("close"), levels.get("atr_5m")
    return Reading(at=start + timedelta(minutes=bar_minutes), side=side_of(summary.get("bias")),
                   close=float(close) if _real(close) else None, atr=float(atr) if _real(atr) and atr > 0 else None,
                   ok=(context.get("integrity") or {}).get("status") == "PASS", as_of=as_of)


def bucket_readings(contexts: Iterable[Any], bar_minutes: int, day: date | None = None) -> list[Reading]:
    """One reading per 5-minute bucket (the newest context in it), oldest first; only ``day`` (IST) when given."""
    by_bucket: dict[datetime, Reading] = {}
    for ctx in contexts:
        r = reading_from_context(ctx, bar_minutes)
        if r is None or (day is not None and r.as_of.astimezone(IST).date() != day):
            continue
        if r.at not in by_bucket or r.as_of > by_bucket[r.at].as_of:
            by_bucket[r.at] = r
    return [by_bucket[k] for k in sorted(by_bucket)]


def stable_bias(readings: list[Reading], confirm_bars: int, band_atr: float) -> dict:
    """The shown side with hysteresis. Returns {side, since, anchor, pending, changes, readings, last}."""
    side, since, anchor = NONE, None, None
    run_side, run = None, 0
    changes = 0
    pending = None
    for r in readings:
        if not r.ok or r.close is None:
            run_side, run, pending = None, 0, None
            continue
        if since is None:
            since, anchor = r.at, r.close
        if r.side == side:
            run_side, run, pending = None, 0, None
            continue
        run = run + 1 if r.side == run_side else 1
        run_side = r.side
        moved = None
        if r.side != NONE:
            sign = 1 if r.side == CALLS else -1
            moved = (r.close - anchor) * sign if anchor is not None else None
        need_move = band_atr * r.atr if r.side != NONE and r.atr is not None else None
        band_ok = r.side == NONE or (moved is not None and need_move is not None and moved >= need_move)
        pending = {"side": r.side, "bars": run, "needed": confirm_bars, "band_ok": band_ok,
                   "moved_points": round(moved, 2) if moved is not None else None,
                   "needed_points": round(need_move, 2) if need_move is not None else None,
                   "atr_missing": r.side != NONE and r.atr is None}
        if run >= confirm_bars and band_ok:
            side, since, anchor = r.side, r.at, r.close
            run_side, run, pending = None, 0, None
            changes += 1
    return {"side": side, "since": since, "anchor": anchor, "pending": pending, "changes": changes,
            "readings": len(readings), "last": readings[-1] if readings else None}

def bias_block(readings: list[Reading], cfg: dict, now: datetime, fresh_seconds: float) -> dict:
    """What the desk shows for the NIFTY bias. UNAVAILABLE (with the reason) when the config is invalid, nothing was
    read today, or the newest reading is stale / not PASS (the last confirmed side is still named, marked so)."""
    base = {"why": BIAS_WHY, "source": "NIFTY context direction (decision cycle, closed Kite 5-minute bars)",
            "constants": None, "information_only": True}
    if not cfg.get("valid"):
        return {**base, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": f"config: {cfg.get('reason')}"}
    base["constants"] = {"confirm_bars": cfg["confirm_bars"], "band_atr": cfg["band_atr"],
                         "bar_minutes": cfg["bar_minutes"], "status": "UNCALIBRATED", "source": cfg["source"]}
    if not readings:
        return {**base, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": "no NIFTY context recorded today yet (the decision cycle publishes one each run in session)"}
    st = stable_bias(readings, cfg["confirm_bars"], cfg["band_atr"])
    last: Reading = st["last"]
    age = (now - last.as_of).total_seconds()
    since = ist_hhmm(st["since"])
    out = {**base, "side": st["side"], "since": st["since"].isoformat() if st["since"] else None, "since_ist": since,
           "anchor": st["anchor"], "pending": st["pending"], "changes_today": st["changes"],
           "age_seconds": round(age, 1), "readings_today": st["readings"]}
    word = SIDE_WORDS[st["side"]]
    if st["since"] is None:
        return {**out, "state": UNAVAILABLE, "side": None, "text": "NIFTY bias unavailable",
                "reason": "no reading with data integrity PASS today yet"}
    if age > fresh_seconds or not last.ok:
        why = f"the NIFTY context is {age:.0f} s old (limit {fresh_seconds:.0f} s)" if age > fresh_seconds \
            else "the newest NIFTY context failed its data checks"
        return {**out, "state": "STALE", "text": f"NIFTY bias: last {word} since {since} (not current)",
                "reason": why}
    text = f"NIFTY bias: {word} since {since}"
    p = st["pending"]
    if p and p["side"] != st["side"]:
        bits = [f"{p['bars']}/{p['needed']} bars"]
        if p["side"] != NONE:
            bits.append("ATR unavailable" if p["atr_missing"] else
                        f"move {p['moved_points']:+.1f} of {p['needed_points']:.1f} pts")
        out["pending_text"] = f"watching for {SIDE_WORDS[p['side']]}: " + ", ".join(bits)
    return {**out, "state": "OK", "text": text, "reason": None}

