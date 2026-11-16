"""Owner decision 5 Nov 2026 13:45 ("Restart the plan"; NIFTY NOV 23450 CE: the trailing stop 594.30 was hit Wed 4 Nov
10:17 and the leg was still held at ~1,129 a day later, its card still saying "Exit" with T3 681.15 as its last target).

A leg still OPEN after its RULE stop was recorded hit (held past the rule stop) restarts the rule plan once per hit:
  * due on a later read once the hit is from an earlier session, or at least ``after_minutes`` old in the same session
    (config/ideas.yaml exits.restart_after_stop, UNCALIBRATED: the stop alert gets its time to be acted on), and only
    while the price is back on the profit side of the stop in force (else the restarted stop would be hit at once);
  * the restart clears the hit from the plan state, so target hits, the extension (target_extension: +1 R targets from
    the first entry's R) and the T-2844 ladder / trail run again from the current price; the stop only ever tightens from
    the stop in force, and your own plan / GTT still wins (an own plan is checked on its own path, a GTT stop hit is
    never restarted);
  * one PLAN_RESTARTED event per restart: "Plan restarted HH:MM · held past the rule stop hit Wed 10:17 · new stop X ·
    next target Y". A later stop hit ends the restarted plan again; it restarts again only after that hit is due.
Pure functions; the Tracker looks up the hit, applies the restart and records the event. Decision support only: nothing
here places, modifies or cancels an order.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

from shared.contracts.session_date import IST
from trades.personal_rules import _hit_time, _iso, _parse
from shared.contracts.numeric import parse_number

PLAN_RESTARTED = "PLAN_RESTARTED"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "ideas.yaml"
RULE_SOURCES = (None, "MIA_RULE")   # a stop hit of the rule (premium stop, its trail, the underlying invalidation)
log = logging.getLogger(__name__)


def load_config(path: Path | str | None = None) -> dict | None:
    """exits.restart_after_stop {after_minutes}; None when missing or invalid (no restart then, logged)."""
    from config_cache import load_yaml_view
    try:
        raw = ((load_yaml_view(path or CONFIG_PATH) or {}).get("exits") or {}).get("restart_after_stop") or {}
    except (OSError, ValueError) as exc:
        log.warning("restart_after_stop config unreadable (no plan restart): %s", exc)
        return None
    minutes = parse_number(raw.get("after_minutes"))
    if minutes is None or minutes < 0:
        log.warning("restart_after_stop config invalid (no plan restart): after_minutes=%r", raw.get("after_minutes"))
        return None
    return {"after_minutes": float(minutes)}


def due(pos: dict, hit: dict | None, now: datetime, cfg: dict | None) -> bool:
    """The rule plan of this held leg restarts now (see the module doc). ``hit`` = the leg's last recorded stop hit
    {type, at, level, stop_source}."""
    if cfg is None or not hit or pos.get("status") != "OPEN" or hit.get("stop_source") not in RULE_SOURCES:
        return False
    if (pos.get("levels") or {}).get("status") != "AVAILABLE":
        return False
    at = _parse(hit.get("at")) if hit.get("at") else None
    ltp, stop = parse_number(pos.get("ltp")), parse_number(pos.get("current_stop"))
    if at is None or ltp is None or stop is None:
        return False
    if any(r.get("after_hit_at") == hit.get("at") for r in pos.get("plan_restarts") or []):
        return False   # once per hit
    sign = 1 if pos.get("side") == "BUY" else -1
    if sign * (ltp - stop) <= 0:
        return False
    later_session = at.astimezone(IST).date() < now.astimezone(IST).date()
    return later_session or now - at >= timedelta(minutes=cfg["after_minutes"])


def record(pos: dict, hit: dict, now: datetime) -> dict:
    """The restart record kept on the leg (plan_restarts)."""
    return {"at": _iso(now), "after_hit_at": hit.get("at"), "after_hit_type": hit.get("type"),
            "after_hit_level": parse_number(hit.get("level")), "stop_before": parse_number(pos.get("current_stop")),
            "hit_words": _hit_time(hit.get("at"))}


def event(pos: dict, restart: dict, now: datetime) -> tuple[str, str, dict]:
    """(text, summary, extra) of the PLAN_RESTARTED event, with the stop and next target the restarted plan has."""
    levels = pos.get("levels") or {}
    targets = [t for t in (parse_number(v) for v in levels.get("targets") or []) if t is not None]
    hit_n = int(pos.get("targets_hit") or 0)
    nxt = (hit_n + 1, targets[hit_n]) if hit_n < len(targets) else None
    stop = parse_number(pos.get("current_stop"))
    hm = now.astimezone(IST).strftime("%H:%M")
    parts = [f"Plan restarted {hm}", f"held past the rule stop hit {restart['hit_words']}".rstrip(),
             f"new stop {stop:,.2f}" if stop is not None else "no stop",
             f"next target T{nxt[0]} {nxt[1]:,.2f}" if nxt else "no target ahead"]
    summary = " · ".join(parts)
    text = (f"{pos.get('tradingsymbol')}: still held after the rule stop was hit ({restart['hit_words']}); the rule "
            f"plan restarts from the price {pos.get('ltp')}: {summary.split(' · ', 1)[1]}. The stop only tightens; "
            "your own plan or GTT stop still wins.")
    extra = {"summary": summary, "level": stop, "previous_stop": restart.get("stop_before"),
             "after_hit_at": restart.get("after_hit_at"), "after_hit_type": restart.get("after_hit_type"),
             "next_target": nxt[1] if nxt else None}
    return text, summary, extra
